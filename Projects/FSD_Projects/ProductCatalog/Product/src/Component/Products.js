import axios from "axios";
import React, { useEffect, useState } from "react";

export default function Products() {
  const [pname, setPName] = useState("");
  const [price, setPrice] = useState("");
  const [quantity, setQuantity] = useState("");
  const [pid, setPId] = useState("");
  const [searchTerm, setSearchTerm] = useState("")
  const [products, setProducts] = useState([]);

  useEffect(() => {
    getProducts();
  }, []);

  function getProducts() {
    axios
      .get("http://localhost:8083/Getproduct")
      .then((response) => {
        setProducts(response.data);
        console.log(response.data);
      })
      .catch((error) => {
        console.log(error);
      });
  }


  function editData(product) {
    setPName(product.pname);
    setPrice(product.pprice);
    setQuantity(product.pqty);
    setPId(product.pid)
    window.scrollTo(0, 0)
  }

  function handleUpdate(e) {
    e.preventDefault();
    const obj = { pname: pname, pprice: price, pqty: quantity };
    axios.put(`http://localhost:8083/UpdateProduct/${pid}`, obj)
      .then((res) => {
        alert(res.data)
        setPName("");
        setPrice("");
        setQuantity("");
        setPId("")
        getProducts()
      })
      .catch((err) => {
        alert(err.message);
        console.log(err);

      })
  }


  function handleDelete(pid) {
    axios.delete(`http://localhost:8083/DeleteProduct/${pid}`)
      .then((res) => {
        alert("Product deleted successfully")
        getProducts()
      })
      .catch((err) => {
        console.log(err)
      })
  }


  function handleSubmit(e) {
    e.preventDefault();
    const obj = { pname: pname, pprice: price, pqty: quantity };
    axios.post('http://localhost:8083/Addproduct', obj)
      .then((res) => {
        alert(res.data)
        console.log(res);
        setPName("");
        setPrice("");
        setQuantity("");
        getProducts()
      })
      .catch((err) => {
        alert(err.message);
        console.log(err);

      })
  }


  const filterData = products.filter((product) => product.pname.toLowerCase().includes(searchTerm.toLowerCase()))

  return (
    <>
      <div className="card w-50 p-3 mx-auto mt-10">
        <h2 className="text-center my-4 text-danger">Products Page</h2>
        <form onSubmit={pid ? handleUpdate : handleSubmit}>
          <label>Enter Product Name:</label>
          <input
            type="text"
            className="form-control mb-3"
            value={pname}
            onChange={(event) => setPName(event.target.value)}
            required
          />
          <label>Enter Product Price:</label>
          <input
            type="number"
            className="form-control mb-3"
            value={price}
            onChange={(event) => setPrice(event.target.value)}
            required
          />
          <label>Enter Product Quantity:</label>
          <input
            type="number"
            className="form-control mb-3"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
            required
          />
          <button className={pid ? "btn btn-warning" : "btn btn-success"} type="submit">
            {pid ? "Update Product" : "Add Product"}
          </button>
        </form>
      </div>
      
      <div>
        <h4 className="text-center my-3 text-danger">View Products</h4>
        <div className="card p-3 mx-auto mt-10">
        <input type="text" className="form-control my-4" placeholder="Search by Product Name" value={searchTerm}
         onChange={(e) => setSearchTerm(e.target.value)} />
        <table className="table  table-striped text-center">
          <thead>
            <tr>
              <th className=" font-monospace">Product ID</th>
              <th className=" font-monospace">Product Name</th>
              <th className=" font-monospace">Product Price</th>
              <th className=" font-monospace">Product Quantity</th>
              <th className=" font-monospace">Update</th>
              <th className=" font-monospace">Delete</th>
            </tr>
          </thead>
          <tbody>
            {filterData.map((product) => {
              return (
                <tr key={product.pid}>
                  <td>{product.pid}</td>
                  <td>{product.pname}</td>
                  <td>{product.pprice}</td>
                  <td>{product.pqty}</td>
                  <td><button className="btn btn-warning" onClick={() => editData(product)}>Update</button></td>
                  <td><button className="btn btn-danger" onClick={() => handleDelete(product.pid)}>Delete</button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
        </div>
      </div>
    </>
  );
}
